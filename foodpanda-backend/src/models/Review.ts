import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface ReviewAttributes {
  id: string;
  userId: string;
  restaurantId: string;
  orderId?: string;
  rating: number;
  comment?: string;
  foodRating?: number;
  deliveryRating?: number;
}

interface ReviewCreationAttributes extends Optional<ReviewAttributes, 'id' | 'orderId' | 'comment' | 'foodRating' | 'deliveryRating'> {}

class Review extends Model<ReviewAttributes, ReviewCreationAttributes> implements ReviewAttributes {
  public id!: string;
  public userId!: string;
  public restaurantId!: string;
  public orderId?: string;
  public rating!: number;
  public comment?: string;
  public foodRating?: number;
  public deliveryRating?: number;
}

Review.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    userId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'user_id',
      references: {
        model: 'users',
        key: 'id',
      },
    },
    restaurantId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'restaurant_id',
      references: {
        model: 'restaurants',
        key: 'id',
      },
    },
    orderId: {
      type: DataTypes.UUID,
      allowNull: true,
      field: 'order_id',
      references: {
        model: 'orders',
        key: 'id',
      },
    },
    rating: {
      type: DataTypes.INTEGER,
      allowNull: false,
      validate: {
        min: 1,
        max: 5,
      },
    },
    comment: {
      type: DataTypes.TEXT,
      allowNull: true,
    },
    foodRating: {
      type: DataTypes.INTEGER,
      allowNull: true,
      field: 'food_rating',
    },
    deliveryRating: {
      type: DataTypes.INTEGER,
      allowNull: true,
      field: 'delivery_rating',
    },
  },
  {
    sequelize,
    modelName: 'Review',
    tableName: 'reviews',
    timestamps: true,
    underscored: true,
  }
);

export default Review;
